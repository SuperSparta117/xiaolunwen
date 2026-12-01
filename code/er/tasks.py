"""Task adapters: load records + gold + split + candidate pools from a YAML config."""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from . import geo_asset as ga
from .features import RecordView, build_view
from .geo_asset import attach_geo, load_poi_asset
from .io import read_csv_sample, read_sql_sample, standardize_property, standardize_transaction


@dataclass
class TaskData:
    task_id: str
    queries: dict[str, dict]
    candidates: list[dict]
    gold: dict[str, set[str]]
    validation_ids: list[str]
    test_ids: list[str]
    query_splits: dict[str, str]
    schema: tuple[str, ...]
    mask_fields: tuple[str, ...]
    candidate_mode: str
    stats: dict[str, Any]
    block_indices: dict[str, list[int]] | None = None
    split_seed: int = 13
    _views: dict[str, RecordView] = field(default_factory=dict, repr=False)

    def pool_indices(self, query_id: str) -> list[int]:
        if self.candidate_mode == "full" or self.block_indices is None:
            return list(range(len(self.candidates)))
        return self.block_indices[query_id]

    def pool_candidates(self, query_id: str) -> list[dict]:
        if self.candidate_mode == "full" or self.block_indices is None:
            return self.candidates
        return [self.candidates[index] for index in self.block_indices[query_id]]

    def pool_size(self, query_id: str) -> int:
        if self.candidate_mode == "full" or self.block_indices is None:
            return len(self.candidates)
        return len(self.block_indices[query_id])

    def views(self) -> dict[str, RecordView]:
        if not self._views:
            for record in list(self.queries.values()) + self.candidates:
                self._views[str(record["id"])] = build_view(record)
        return self._views


def _mapping_gold(path: Path, queries: Mapping[str, dict]) -> dict[str, set[str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    gold: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        query_id = str(row.get("sql_village_id", "")).strip()
        candidate_id = str(row.get("csv_yuyue_id", "")).strip()
        if query_id in queries and candidate_id:
            gold[query_id].add(candidate_id)
    return dict(gold)


def load_task_a(cfg: dict[str, Any]) -> TaskData:
    source = cfg["data"]["source"]
    query_path = Path(source["query"])
    candidate_path = Path(source["candidate"])
    mapping_path = Path(source["mapping"])
    poi_path = Path(source["poi"])
    admin_path = Path(source.get("admin") or "")
    if admin_path:
        ga.ADMIN_PATH = admin_path
        ga.reset_admin_center_cache()
    poi_index, _ = load_poi_asset(poi_path)
    queries = {
        str(row["village_id"]): attach_geo(standardize_property(row), "property", poi_index)
        for row in read_sql_sample(query_path, 10_000_000)
    }
    candidates = [
        attach_geo(standardize_transaction(row), "transaction", poi_index)
        for row in read_csv_sample(candidate_path, 10_000_000)
    ]
    gold = _mapping_gold(mapping_path, queries)

    split_manifest_path = Path(cfg["data"]["split_manifest"])
    split_manifest = json.loads(split_manifest_path.read_text(encoding="utf-8"))
    query_splits = dict(split_manifest["seed_manifests"][str(cfg["data"]["split_seed"])]["query_splits"])

    validation_ids = sorted(qid for qid, part in query_splits.items() if part == "validation" and qid in gold)
    test_ids = sorted(qid for qid, part in query_splits.items() if part == "test" and qid in gold)
    stats = {
        "query_count_total": len(queries),
        "candidate_count": len(candidates),
        "mapped_positive_query_count": len(gold),
        "gold_pair_count": sum(map(len, gold.values())),
        "unknown_query_count": len(queries) - len(gold),
        "validation_query_count": len(validation_ids),
        "test_query_count": len(test_ids),
    }
    return TaskData(
        task_id="A",
        queries=queries,
        candidates=candidates,
        gold=gold,
        validation_ids=validation_ids,
        test_ids=test_ids,
        query_splits=query_splits,
        schema=tuple(cfg["features"]["schema"]),
        mask_fields=tuple(cfg["masking"]["fields"]),
        candidate_mode=str(cfg["candidates"]["mode"]),
        stats=stats,
        split_seed=int(cfg["data"]["split_seed"]),
    )


def load_task_b(cfg: dict[str, Any]) -> TaskData:
    from . import b_data

    source = cfg["data"].get("source", {})
    if source.get("workbook"):
        b_data.B_WORKBOOK = Path(source["workbook"])
    if source.get("poi"):
        b_data.B_POI = Path(source["poi"])
    if source.get("admin"):
        b_data.B_ASSET2 = Path(source["admin"])
    b_data.ga.ADMIN_PATH = b_data.B_ASSET2
    b_data.ga.reset_admin_center_cache()
    if source.get("workbook"):
        # cache files must follow the workbook override
        b_data.RECORD_CACHE = Path(cfg["data"]["assets_dir"]) / "b_records.tsv"
        b_data.RECORD_META = Path(cfg["data"]["assets_dir"]) / "b_records.meta.json"

    queries, candidates, gold_one_to_one, _stats = b_data.build_records(b_data.read_workbook())
    gold = {query_id: {candidate_id} for query_id, candidate_id in gold_one_to_one.items()}

    split_manifest_path = Path(cfg["data"]["split_manifest"])
    split = json.loads(split_manifest_path.read_text(encoding="utf-8"))
    query_splits = dict(split["query_splits"])
    validation_ids = sorted(qid for qid, part in query_splits.items() if part == "validation" and qid in gold)
    test_ids = sorted(qid for qid, part in query_splits.items() if part == "test" and qid in gold)

    block_indices: dict[str, list[int]] | None = None
    if str(cfg["candidates"]["mode"]) == "district":
        by_area: dict[str, list[int]] = defaultdict(list)
        for index, candidate in enumerate(candidates):
            by_area[str(candidate.get("area") or "")].append(index)
        block_indices = {qid: by_area[str(query.get("area") or "")] for qid, query in queries.items()}

    stats = {
        "query_count_total": len(queries),
        "candidate_count": len(candidates),
        "mapped_positive_query_count": len(gold),
        "gold_pair_count": sum(map(len, gold.values())),
        "unknown_query_count": len(queries) - len(gold),
        "validation_query_count": len(validation_ids),
        "test_query_count": len(test_ids),
    }
    return TaskData(
        task_id="B",
        queries=queries,
        candidates=candidates,
        gold=gold,
        validation_ids=validation_ids,
        test_ids=test_ids,
        query_splits=query_splits,
        schema=tuple(cfg["features"]["schema"]),
        mask_fields=tuple(cfg["masking"]["fields"]),
        candidate_mode=str(cfg["candidates"]["mode"]),
        stats=stats,
        block_indices=block_indices,
        split_seed=int(split.get("seed", cfg["data"]["split_seed"])),
    )


def load_task(cfg: dict[str, Any]) -> TaskData:
    adapter = str(cfg["data"].get("adapter") or cfg["task"]).lower()
    if adapter in {"a", "task_a"}:
        return load_task_a(cfg)
    if adapter in {"b", "task_b"}:
        return load_task_b(cfg)
    raise ValueError(f"unknown data adapter: {adapter!r}")
