"""Build split / pair-asset files from a YAML config.

The experiment runner never rebuilds assets implicitly; run
``run_pipeline.py --config ... --stages assets`` when the frozen asset version
must be regenerated.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from .split import build_split_manifest
from .training_data import build_pair_feature_assets


def _assets(cfg: Mapping[str, Any]) -> dict[str, Any]:
    return dict(cfg.get("assets") or {})


def build_task_a_assets(cfg: Mapping[str, Any]) -> dict[str, object]:
    source = cfg["data"]["source"]
    assets_dir = Path(cfg["data"]["assets_dir"])
    split_manifest = Path(cfg["data"]["split_manifest"])
    settings = _assets(cfg)
    manifest = build_split_manifest(
        split_manifest.parent,
        mapping_path=Path(source["mapping"]),
        seeds=tuple(settings.get("split_seeds") or (cfg["data"]["split_seed"],)),
        ratios=tuple(settings.get("split_ratios") or (0.7, 0.15, 0.15)),
        version=str(settings.get("split_version") or "split-v1"),
    )
    pairs = build_pair_feature_assets(
        assets_dir,
        split_manifest_path=split_manifest,
        split_seed=int(cfg["data"]["split_seed"]),
        negative_ratio=int(settings.get("negative_ratio") or 3),
        candidate_source=str(settings.get("candidate_source") or "full"),
        query_path=Path(source["query"]),
        candidate_path=Path(source["candidate"]),
        mapping_path=Path(source["mapping"]),
        poi_path=Path(source["poi"]),
    )
    return {"split": manifest.get("counts"), "pairs": pairs.get("split_files")}


def build_task_b_assets(cfg: Mapping[str, Any]) -> dict[str, object]:
    from . import b_data

    source = cfg["data"].get("source") or {}
    assets_dir = Path(cfg["data"]["assets_dir"])
    if source.get("workbook"):
        b_data.B_WORKBOOK = Path(source["workbook"])
    if source.get("poi"):
        b_data.B_POI = Path(source["poi"])
    if source.get("admin"):
        b_data.B_ASSET2 = Path(source["admin"])
    b_data.RECORD_CACHE = assets_dir / "b_records.tsv"
    b_data.RECORD_META = assets_dir / "b_records.meta.json"
    b_data.ga.ADMIN_PATH = b_data.B_ASSET2
    b_data.ga.reset_admin_center_cache()

    settings = _assets(cfg)
    rows = b_data.read_workbook()
    queries, candidates, gold, stats = b_data.build_records(rows)
    split = b_data.build_split(
        queries,
        candidates,
        gold,
        assets_dir,
        seed=int(cfg["data"]["split_seed"]),
        ratios=tuple(settings.get("split_ratios") or (0.7, 0.15, 0.15)),
    )
    pairs = b_data.build_pairs(
        queries,
        candidates,
        gold,
        split,
        assets_dir,
        negative_ratio=int(settings.get("negative_ratio") or 3),
    )
    return {"stats": stats, "split": split["counts"], "pairs": pairs.get("split_files")}


def build_assets(cfg: Mapping[str, Any]) -> dict[str, object]:
    if cfg["task"] == "A":
        return build_task_a_assets(cfg)
    return build_task_b_assets(cfg)
