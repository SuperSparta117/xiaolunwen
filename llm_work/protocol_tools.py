"""Read-only protocol tools for the open-data Code-AutoML evaluation.

The tools expose split membership, candidate-pool membership, training labels,
validation gold labels and masking IDs.  They do not read or return any Full
Model feature matrix or feature values.  Test labels are intentionally hidden.
"""
from __future__ import annotations

import csv
import json
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "code"))

from er import eval as ev  # noqa: E402
from er.pipeline_config import load_config  # noqa: E402
from er.tasks import load_task  # noqa: E402

TASK_CONFIG = {
    "A": PROJECT_ROOT / "configs/task_a.yaml",
    "B": PROJECT_ROOT / "configs/task_b.yaml",
}
SPLIT_MANIFEST = {
    "A": PROJECT_ROOT / "code/split_manifest_full/split_manifest.json",
    "B": PROJECT_ROOT / "code/b_assets_v1/split_manifest.json",
}
PAIRS_TRAIN = {
    "A": PROJECT_ROOT / "code/training_assets_full_v5/pairs_train.csv",
    "B": PROJECT_ROOT / "code/b_assets_v1/pairs_train.csv",
}
MASK_SEED = 42


@lru_cache(maxsize=2)
def _task(task: str):
    task = str(task).upper()
    if task not in TASK_CONFIG:
        raise ValueError("task must be 'A' or 'B'")
    return load_task(load_config(TASK_CONFIG[task]))


@lru_cache(maxsize=2)
def _split_manifest(task: str) -> dict[str, Any]:
    return json.loads(SPLIT_MANIFEST[str(task).upper()].read_text(encoding="utf-8"))


def _query_split_map(task: str) -> dict[str, str]:
    task = str(task).upper()
    manifest = _split_manifest(task)
    if task == "A":
        return dict(manifest["seed_manifests"]["13"]["query_splits"])
    return dict(manifest["query_splits"])


def get_task_info(task: str) -> dict[str, Any]:
    """Return task-level protocol metadata (not Full Model features).

    Args:
        task: "A" or "B".
    """
    task = str(task).upper()
    t = _task(task)
    manifest = _split_manifest(task)
    counts = manifest.get("counts", {})
    if task == "A":
        query_split_counts = manifest.get("seed_manifests", {}).get("13", {}).get("query_counts")
    else:
        query_split_counts = counts.get("query_counts")
    return {
        "task": task,
        "split_seed": t.split_seed,
        "mask_seed": MASK_SEED,
        "ratios": manifest.get("ratios"),
        "query_split_counts": query_split_counts,
        "candidate_pool": t.candidate_mode,
        "query_count": len(t.queries),
        "candidate_count": len(t.candidates),
        "schema": "not exposed (Full Model feature schema)",
    }


def get_split_queries(task: str, split: str, offset: int = 0, limit: int = 1000) -> dict[str, Any]:
    """Return query IDs in a train/validation/test split (paginated).

    Args:
        task: "A" or "B".
        split: "train", "validation" or "test".
        offset: Zero-based offset.
        limit: Max rows (1..5000).
    """
    task = str(task).upper()
    split = str(split).lower()
    if split not in {"train", "validation", "test"}:
        raise ValueError("split must be train, validation or test")
    offset = max(0, int(offset))
    limit = max(1, min(int(limit), 5000))
    mapping = _query_split_map(task)
    qids = [qid for qid, name in mapping.items() if name == split]
    return {
        "task": task, "split": split, "offset": offset,
        "total": len(qids), "query_ids": qids[offset:offset + limit],
    }


def get_candidate_pool(
    task: str,
    query_id: str,
    offset: int = 0,
    limit: int = 1000,
) -> dict[str, Any]:
    """Return candidate IDs in the evaluation pool for one query.

    Args:
        task: "A" or "B".
        query_id: Query entity ID.
        offset: Zero-based offset.
        limit: Max IDs (1..5000).
    """
    task = str(task).upper()
    t = _task(task)
    offset = max(0, int(offset))
    limit = max(1, min(int(limit), 5000))
    try:
        indices = list(t.pool_indices(str(query_id)))
    except KeyError as exc:
        raise KeyError(f"unknown query_id: {query_id}") from exc
    ids = [str(t.candidates[index]["id"]) for index in indices]
    return {
        "task": task, "query_id": str(query_id), "offset": offset,
        "total": len(ids), "candidate_ids": ids[offset:offset + limit],
    }


@lru_cache(maxsize=2)
def _train_pairs(task: str) -> list[dict[str, Any]]:
    task = str(task).upper()
    rows = []
    with PAIRS_TRAIN[task].open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            rows.append({
                "query_id": str(row["query_id"]),
                "candidate_id": str(row["candidate_id"]),
                "label": int(row["label"]),
            })
    return rows


def get_train_pairs(task: str, offset: int = 0, limit: int = 200) -> dict[str, Any]:
    """Return labeled training pairs without feature columns (paginated).

    Args:
        task: "A" or "B".
        offset: Zero-based offset.
        limit: Max rows (1..1000).
    """
    task = str(task).upper()
    offset = max(0, int(offset))
    limit = max(1, min(int(limit), 1000))
    rows = _train_pairs(task)
    return {
        "task": task, "offset": offset, "total": len(rows),
        "pairs": rows[offset:offset + limit],
    }


def get_gold_candidates(task: str, split: str, query_id: str) -> dict[str, Any]:
    """Return gold candidate IDs for a train/validation query.

    Test gold labels are hidden in the clean protocol.  Validation gold is
    available because the evaluation threshold is selected on validation.

    Args:
        task: "A" or "B".
        split: "train" or "validation" (``test`` is rejected).
        query_id: Query entity ID.
    """
    task = str(task).upper()
    split = str(split).lower()
    if split not in {"train", "validation", "test"}:
        raise ValueError("split must be train, validation or test")
    if split == "test":
        raise PermissionError("test gold labels are hidden in the clean protocol")
    actual_split = _query_split_map(task).get(str(query_id))
    if actual_split != split:
        raise KeyError(
            f"query_id {query_id} is not in the {split} split "
            f"(manifest split: {actual_split!r})"
        )
    t = _task(task)
    return {
        "task": task, "split": split, "query_id": str(query_id),
        "gold_candidate_ids": sorted(str(v) for v in t.gold.get(str(query_id), set())),
    }


@lru_cache(maxsize=2)
def _masked_ids(task: str, rho: float) -> tuple[tuple[str, ...], tuple[str, ...]]:
    task = str(task).upper()
    t = _task(task)
    candidate_ids = [str(c["id"]) for c in t.candidates]
    qflags = ev.mask_flags(t.queries, MASK_SEED, float(rho))
    cflags = ev.mask_flags(candidate_ids, MASK_SEED, float(rho))
    return tuple(qids for qids, flag in qflags.items() if flag), tuple(cids for cids, flag in cflags.items() if flag)


def get_masks(task: str, rho: float) -> dict[str, Any]:
    """Return masking IDs for a rho setting (name masking, not features).

    Args:
        task: "A" or "B".
        rho: Masking ratio in {0, 0.3, 0.6, 1.0}.
    """
    task = str(task).upper()
    qids, cids = _masked_ids(task, float(rho))
    return {
        "task": task, "rho": float(rho), "mask_seed": MASK_SEED,
        "mask_fields": ["name_exact", "name_similarity"],
        "masked_query_ids": list(qids),
        "masked_candidate_ids": list(cids),
    }
