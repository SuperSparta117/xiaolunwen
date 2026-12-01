"""YAML-driven pipeline configuration.

One YAML file fully describes a task run: data sources and field mappings,
feature schema/groups, candidate-pool mode, masking, model configs, baselines,
threshold policy and output locations. The same runner is used for Task A and
Task B; only the values in the YAML change.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

import yaml

from .features import ALL_GROUPS, FIELD_GROUP, SCHEMA_16, SCHEMA_22, normalize_groups

ROOT = Path(__file__).resolve().parents[2]

DEFAULT_CONFIG: dict[str, Any] = {
    "task": "",
    "data": {
        "adapter": "",
        "assets_dir": "",
        "split_manifest": "",
        "split_seed": 13,
        "source": {},
        "field_map": {},
    },
    "features": {
        "schema": "base16",
        "structure_source": [],
        "admin_center": True,
    },
    "assets": {
        "split_seeds": [13, 29, 47, 71, 101],
        "split_ratios": [0.7, 0.15, 0.15],
        "split_version": "split-v1",
        "negative_ratio": 3,
        "candidate_source": "full",
    },
    "candidates": {"mode": "full"},
    "masking": {
        "fields": ["name_exact", "name_similarity"],
        "seed": 42,
        "ratios": [0.0, 0.3, 0.6, 1.0],
    },
    "models": [],
    "lightgbm": {
        "learning_rate": 0.04,
        "num_leaves": 31,
        "min_child_samples": 20,
        "feature_fraction": 0.9,
        "bagging_fraction": 0.9,
        "bagging_freq": 1,
        "num_boost_round": 300,
        "early_stopping": 30,
        "num_threads": 1,
    },
    "evaluation": {
        "histogram_bins": 20000,
        "query_state": "complete_positive_set",
        "label_caveat": "",
        "candidate_pool": None,
    },
    "baselines": {
        "methods": ["fs", "bm25f", "bge", "ditto"],
        "normalization": "minmax",
        "model_type": "baseline",
        "ditto": {"train_limit": None, "query_limit": None},
    },
    "scoring": {"mode": "disk", "batch_size": 256, "cache_dir": ""},
    "output": {
        "dir": "",
        "baseline_dir": "",
        "comparison": "full_candidate_comparison.csv",
        "manifest": "manifest.json",
        "query_sets": "files",
        "query_set_pattern": "rho_{rho}_{method}_query_sets.csv",
        "merged": "",
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = {key: (dict(value) if isinstance(value, dict) else value) for key, value in base.items()}
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _resolve(value: str | Path) -> Path:
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def load_config(path: str | Path) -> dict[str, Any]:
    """Load and validate one YAML task configuration."""
    source = _resolve(path)
    raw = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    cfg = _deep_merge(DEFAULT_CONFIG, raw)
    cfg["config_path"] = str(source)

    task = str(cfg.get("task") or "").strip().upper()
    if task not in {"A", "B"}:
        raise ValueError(f"task must be A or B, got {cfg.get('task')!r}")
    cfg["task"] = task

    schema_name = str(cfg["features"].get("schema") or "base16")
    if schema_name not in {"base16", "base22"}:
        raise ValueError(f"features.schema must be base16/base22, got {schema_name!r}")
    cfg["features"]["schema_name"] = schema_name
    cfg["features"]["schema"] = SCHEMA_22 if schema_name == "base22" else SCHEMA_16

    masking_fields = tuple(cfg["masking"].get("fields") or ())
    unknown = set(masking_fields) - set(cfg["features"]["schema"])
    if unknown:
        raise ValueError(f"masking fields not in schema: {sorted(unknown)}")
    cfg["masking"]["fields"] = masking_fields
    cfg["masking"]["ratios"] = tuple(float(value) for value in cfg["masking"]["ratios"])

    if not cfg["models"]:
        raise ValueError("models must not be empty")
    schema_groups = {FIELD_GROUP[field] for field in cfg["features"]["schema"]}
    for model in cfg["models"]:
        if not model.get("name"):
            raise ValueError("each model needs a name")
        groups = model.get("groups", "all")
        resolved = normalize_groups(None if groups == "all" else groups)
        # a base16 task has no structure fields even when the model says "all"
        model["groups"] = sorted(resolved & schema_groups)
        if model.get("rule") not in {None, "exact"}:
            raise ValueError(f"unsupported rule: {model.get('rule')!r}")

    cfg["data"]["assets_dir"] = str(_resolve(cfg["data"]["assets_dir"]))
    if cfg["data"].get("split_manifest"):
        cfg["data"]["split_manifest"] = str(_resolve(cfg["data"]["split_manifest"]))
    for key, value in list(cfg["data"].get("source", {}).items()):
        cfg["data"]["source"][key] = str(_resolve(value))
    cfg["output"]["dir"] = str(_resolve(cfg["output"]["dir"]))
    if cfg["scoring"].get("cache_dir"):
        cfg["scoring"]["cache_dir"] = str(_resolve(cfg["scoring"]["cache_dir"]))
    return cfg


def selected_models(cfg: dict[str, Any], names: Iterable[str] | None = None) -> list[dict[str, Any]]:
    wanted = {name.strip() for name in names or [] if name.strip()}
    if not wanted:
        return list(cfg["models"])
    selected = [model for model in cfg["models"] if model["name"] in wanted]
    missing = wanted - {model["name"] for model in selected}
    if missing:
        raise ValueError(f"unknown model names: {sorted(missing)}")
    return selected


def feature_groups(cfg: dict[str, Any]) -> frozenset[str]:
    return frozenset().union(*(frozenset(model["groups"]) for model in cfg["models"]))
