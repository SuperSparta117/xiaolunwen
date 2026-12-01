"""Generic experiment runner shared by Task A and Task B.

Both tasks use the same stages:

    load assets -> encode pair features -> train/score models
                -> validation threshold -> test set aggregation

Only the task adapter (records, gold, split, candidate pool) and the YAML
parameters differ. Full-library (A) and district-block (B) candidate pools are
both expressed as ``TaskData.pool_indices``; scoring is matrix based in both
cases, which keeps the two tasks on exactly the same code path.
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np

from . import eval as ev
from .features import FIELD_GROUP, encode_pair, encode_row
from .lightgbm_model import NativeLightGBMModel
from .tasks import TaskData


def _safe(name: str) -> str:
    return name.replace(" ", "_").replace("/", "_")


def _json_hash(payload: object) -> str:
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _data_fingerprint(assets_dir: Path) -> str:
    digest = hashlib.sha256()
    for name in ("pairs_train.csv", "pairs_validation.csv", "pairs_test.csv", "feature_manifest.json"):
        path = assets_dir / name
        digest.update(name.encode("utf-8"))
        digest.update(path.read_bytes() if path.exists() else b"<missing>")
    return digest.hexdigest()


def _source_hashes(cfg: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    """SHA-256 for every configured source file (records, mapping, POI, admin)."""
    result: dict[str, dict[str, str]] = {}
    for key, value in (cfg["data"].get("source") or {}).items():
        path = Path(str(value))
        if path.exists():
            result[key] = {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        else:
            result[key] = {"path": str(path), "sha256": ""}
    return result


def mask_rows(
    rows: Iterable[dict[str, str]],
    mask_q: Mapping[str, bool],
    mask_c: Mapping[str, bool],
    fields: Sequence[str],
) -> list[dict[str, str]]:
    masked_rows: list[dict[str, str]] = []
    for row in rows:
        masked = bool(mask_q.get(row.get("query_id", ""), False) or mask_c.get(row.get("candidate_id", ""), False))
        if masked:
            masked_rows.append({**row, **{field: "0" for field in fields}})
        else:
            masked_rows.append(dict(row))
    return masked_rows


@dataclass
class SplitMatrix:
    x: np.ndarray
    labels: np.ndarray
    candidate_ids: list[str]
    spans: list[tuple[str, int, int]]
    pool_sizes: dict[str, int]

    def predictions(self, scores: np.ndarray, gold: Mapping[str, set[str]]) -> Iterable[tuple[str, set[str], Sequence[str], np.ndarray]]:
        for query_id, start, end in self.spans:
            yield query_id, gold.get(query_id, set()), self.candidate_ids[start:end], scores[start:end]


def build_matrix(task: TaskData, ids: Sequence[str], schema: Sequence[str]) -> SplitMatrix:
    views = task.views()
    rows: list[list[float]] = []
    labels: list[int] = []
    candidate_ids: list[str] = []
    spans: list[tuple[str, int, int]] = []
    pool_sizes: dict[str, int] = {}
    for query_id in ids:
        query_view = views[query_id]
        start = len(candidate_ids)
        gold = task.gold.get(query_id, set())
        for index in task.pool_indices(query_id):
            candidate = task.candidates[index]
            candidate_id = str(candidate["id"])
            rows.append(encode_pair(query_view, views[candidate_id], schema=schema))
            labels.append(int(candidate_id in gold))
            candidate_ids.append(candidate_id)
        spans.append((query_id, start, len(candidate_ids)))
        pool_sizes[query_id] = len(task.pool_indices(query_id))
    return SplitMatrix(
        x=np.asarray(rows, dtype=np.float32),
        labels=np.asarray(labels, dtype=np.int8),
        candidate_ids=candidate_ids,
        spans=spans,
        pool_sizes=pool_sizes,
    )


def _model_matrix(
    matrix: SplitMatrix,
    model: Mapping[str, Any],
    schema: Sequence[str],
    mask_q: Mapping[str, bool],
    mask_c: Mapping[str, bool],
) -> np.ndarray:
    x = matrix.x.copy()
    groups = set(model["groups"])
    for index, field in enumerate(schema):
        if FIELD_GROUP[field] not in groups:
            x[:, index] = 0.0
    row_mask = np.zeros(x.shape[0], dtype=bool)
    for query_id, start, end in matrix.spans:
        if mask_q.get(query_id, False):
            row_mask[start:end] = True
    if row_mask.any() or mask_c:
        candidate_mask = np.asarray([bool(mask_c.get(candidate_id, False)) for candidate_id in matrix.candidate_ids], dtype=bool)
        row_mask |= candidate_mask
    if row_mask.any():
        for field in ("name_exact", "name_similarity"):
            if field in schema:
                x[row_mask, schema.index(field)] = 0.0
    return x


def _train_model(
    cfg: Mapping[str, Any],
    task: TaskData,
    model: Mapping[str, Any],
    train_rows: list[dict[str, str]],
    validation_rows: list[dict[str, str]],
    seed: int,
) -> NativeLightGBMModel | None:
    if model.get("rule") == "exact":
        return None
    import lightgbm as lgb

    schema = task.schema
    groups = model["groups"]
    x_train = np.asarray([encode_row(row, schema=schema, groups=groups) for row in train_rows], dtype=float)
    y_train = np.asarray([float(row.get("label") or 0) for row in train_rows], dtype=float)
    x_valid = np.asarray([encode_row(row, schema=schema, groups=groups) for row in validation_rows], dtype=float)
    y_valid = np.asarray([float(row.get("label") or 0) for row in validation_rows], dtype=float)
    params_cfg = dict(cfg["lightgbm"])
    params = {
        "objective": "binary",
        "metric": "binary_logloss",
        "learning_rate": float(params_cfg["learning_rate"]),
        "num_leaves": int(params_cfg["num_leaves"]),
        "min_child_samples": int(params_cfg["min_child_samples"]),
        "feature_fraction": float(params_cfg["feature_fraction"]),
        "bagging_fraction": float(params_cfg["bagging_fraction"]),
        "bagging_freq": int(params_cfg["bagging_freq"]),
        "seed": seed,
        "feature_fraction_seed": seed,
        "bagging_seed": seed,
        "data_random_seed": seed,
        "verbosity": -1,
        "num_threads": int(params_cfg["num_threads"]),
    }
    train_set = lgb.Dataset(x_train, label=y_train, feature_name=list(schema), free_raw_data=False)
    valid_set = lgb.Dataset(x_valid, label=y_valid, feature_name=list(schema), reference=train_set, free_raw_data=False)
    booster = lgb.train(
        params,
        train_set,
        num_boost_round=int(params_cfg["num_boost_round"]),
        valid_sets=[valid_set],
        valid_names=["validation"],
        callbacks=[lgb.early_stopping(int(params_cfg["early_stopping"]), verbose=False)],
    )
    return NativeLightGBMModel(booster)


def predict_scores(model: NativeLightGBMModel | None, x: np.ndarray, rule: str | None) -> np.ndarray:
    if rule == "exact":
        return x[:, 0].astype(np.float64)
    if model is None:
        return np.zeros(x.shape[0], dtype=np.float64)
    return np.asarray([row[1] for row in model.predict_proba(x)], dtype=np.float64)


def _query_set_path(cfg: Mapping[str, Any], output_dir: Path, rho: float, method: str) -> Path:
    pattern = cfg["output"].get("query_set_pattern") or "rho_{rho}_{method}_query_sets.csv"
    filename = pattern.format(rho=f"{rho:g}", method=_safe(method))
    if cfg["output"].get("query_sets") == "dir":
        return output_dir / "query_sets" / filename
    return output_dir / filename


def run_main(
    cfg: Mapping[str, Any],
    task: TaskData,
    *,
    ratios: Sequence[float] | None = None,
    models: Sequence[str] | None = None,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    from .pipeline_config import selected_models

    assets_dir = Path(cfg["data"]["assets_dir"])
    output_dir = output_dir or Path(cfg["output"]["dir"])
    output_dir.mkdir(parents=True, exist_ok=True)
    ratios = tuple(ratios if ratios is not None else cfg["masking"]["ratios"])
    models = selected_models(dict(cfg), models)
    seed = int(cfg["masking"]["seed"])
    schema = task.schema
    train_rows = ev.read_rows(assets_dir / "pairs_train.csv")
    validation_rows = ev.read_rows(assets_dir / "pairs_validation.csv")

    validation_matrix = build_matrix(task, task.validation_ids, schema)
    test_matrix = build_matrix(task, task.test_ids, schema)
    print(
        f"[{task.task_id}] validation={validation_matrix.x.shape} test={test_matrix.x.shape} "
        f"schema={len(schema)} models={len(models)}",
        flush=True,
    )

    comparison_path = output_dir / cfg["output"]["comparison"]
    fields = ev.summary_fields(candidate_pool=bool(cfg["evaluation"].get("candidate_pool")))
    candidate_pool = cfg["evaluation"].get("candidate_pool")
    summary_rows: list[dict[str, Any]] = []
    with comparison_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for rho in ratios:
            mask_q = ev.mask_flags(task.queries, seed, rho)
            mask_c = ev.mask_flags([candidate["id"] for candidate in task.candidates], seed, rho)
            masked_train = mask_rows(train_rows, mask_q, mask_c, task.mask_fields)
            masked_validation = mask_rows(validation_rows, mask_q, mask_c, task.mask_fields)
            for model in models:
                print(f"[{task.task_id}] rho={rho} model={model['name']} train ...", flush=True)
                trained = _train_model(cfg, task, model, masked_train, masked_validation, seed)

                x_validation = _model_matrix(validation_matrix, model, schema, mask_q, mask_c)
                validation_scores = predict_scores(trained, x_validation, model.get("rule"))
                histogram_bins = int(cfg["evaluation"].get("histogram_bins") or ev.HISTOGRAM_BINS)
                positive, negative = ev.histogram_from_scores(validation_scores, validation_matrix.labels, bins=histogram_bins)
                threshold = ev.threshold_from_histogram(positive, negative)

                x_test = _model_matrix(test_matrix, model, schema, mask_q, mask_c)
                test_scores = predict_scores(trained, x_test, model.get("rule"))
                query_path = _query_set_path(cfg, output_dir, rho, model["name"])
                predictions = test_matrix.predictions(test_scores, task.gold)
                model_type = "rule" if model.get("rule") else "lightgbm"
                pool_sizes = test_matrix.pool_sizes
                if cfg["evaluation"].get("candidate_count") == "constant" or task.candidate_mode == "full":
                    candidate_count: float = len(task.candidates)
                else:
                    candidate_count = round(float(np.mean(list(pool_sizes.values()))), 2)
                row = ev.aggregate_predictions(
                    predictions,
                    threshold=threshold,
                    rho=rho,
                    method=model["name"],
                    pool_sizes=pool_sizes,
                    output_path=query_path,
                    model_type=model_type,
                    candidate_count_per_query=candidate_count,
                    query_label_state=str(cfg["evaluation"]["query_state"]),
                    evaluation_label_caveat=str(cfg["evaluation"]["label_caveat"]),
                    candidate_pool=candidate_pool,
                )
                writer.writerow(row)
                handle.flush()
                summary_rows.append(row)
                print(
                    f"[{task.task_id}] rho={rho} {model['name']} "
                    f"F1={row['f1']:.4f} P={row['precision']:.4f} R={row['recall']:.4f} tau={threshold:.4f}",
                    flush=True,
                )
                del trained, x_validation, validation_scores, x_test, test_scores

    manifest = {
        "task_id": task.task_id,
        "config_path": cfg.get("config_path"),
        "protocol": "full_candidate_library" if task.candidate_mode == "full" else "district_block_candidate_pool",
        "candidate_mode": task.candidate_mode,
        "candidate_count": len(task.candidates),
        "schema": list(schema),
        "feature_groups": {model["name"]: list(model["groups"]) for model in models},
        "methods": [model["name"] for model in models],
        "ratios": list(ratios),
        "seed": seed,
        "split_seed": task.split_seed,
        "stats": task.stats,
        "data_fingerprint": _data_fingerprint(assets_dir),
        "data_sources": _source_hashes(cfg),
        "config_sha256": _json_hash(dict(cfg)),
        "evaluation": dict(cfg["evaluation"]),
        "caveats": [
            cfg["evaluation"].get("label_caveat", ""),
        ],
    }
    (output_dir / cfg["output"]["manifest"]).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[{task.task_id}] comparison -> {comparison_path}", flush=True)
    return {"comparison": str(comparison_path), "rows": summary_rows, "manifest": manifest}


# ---------------------------------------------------------------------------
# Baselines
# ---------------------------------------------------------------------------


def _scorers(methods: Sequence[str]) -> dict[str, tuple[str, Any, str]]:
    registry: dict[str, tuple[str, Any, str]] = {}
    from .baselines_classic import BM25FScorer, FellegiSunterScorer

    if "fs" in methods:
        registry["fs"] = ("Fellegi-Sunter", FellegiSunterScorer, "supervised")
    if "bm25f" in methods:
        registry["bm25f"] = ("BM25F", BM25FScorer, "unsupervised")
    if "bge" in methods:
        from .baselines_neural import BgeM3Scorer

        registry["bge"] = ("BGE-M3", BgeM3Scorer, "pretrained")
    if "ditto" in methods:
        from .baselines_neural import DittoScorer

        registry["ditto"] = ("Ditto (Chinese RoBERTa)", DittoScorer, "supervised")
    return registry


def _score_baseline(
    task: TaskData,
    ids: Sequence[str],
    scorer,
    mask_q: Mapping[str, bool],
    masked_candidates: Sequence[bool],
) -> tuple[np.ndarray, np.ndarray, list[tuple[str, int, int]]]:
    scores: list[float] = []
    labels: list[int] = []
    spans: list[tuple[str, int, int]] = []
    full = task.candidate_mode == "full"
    for query_id in ids:
        indices = None if full else task.pool_indices(query_id)
        values = scorer.score_query(
            task.queries[query_id],
            task.candidates,
            mask_q.get(query_id, False),
            list(masked_candidates),
            indices=indices,
        )
        start = len(scores)
        scores.extend(float(value) for value in values)
        gold = task.gold.get(query_id, set())
        for index in (range(len(task.candidates)) if indices is None else indices):
            labels.append(int(str(task.candidates[index]["id"]) in gold))
        spans.append((query_id, start, len(scores)))
    return np.asarray(scores, dtype=np.float64), np.asarray(labels, dtype=np.int8), spans


def run_baselines(
    cfg: Mapping[str, Any],
    task: TaskData,
    *,
    methods: Sequence[str] | None = None,
    ratios: Sequence[float] | None = None,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    output_dir = output_dir or Path(
        cfg["output"].get("baseline_dir") or (Path(cfg["output"]["dir"]).parent / "baseline_results")
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    if cfg["output"].get("query_sets") == "dir":
        (output_dir / "query_sets").mkdir(parents=True, exist_ok=True)
    methods = list(methods or cfg["baselines"]["methods"])
    ratios = tuple(ratios if ratios is not None else cfg["masking"]["ratios"])
    seed = int(cfg["masking"]["seed"])
    assets_dir = Path(cfg["data"]["assets_dir"])
    train_rows = ev.read_rows(assets_dir / "pairs_train.csv")
    registry = _scorers(methods)
    candidate_ids = [str(candidate["id"]) for candidate in task.candidates]
    fields = ev.summary_fields(candidate_pool=bool(cfg["evaluation"].get("candidate_pool")))
    comparison_path = output_dir / "baseline_comparison.csv"
    rows: list[dict[str, Any]] = []
    ditto_cfg = cfg["baselines"].get("ditto", {}) or {}

    for rho in ratios:
        mask_q = ev.mask_flags(task.queries, seed, rho)
        mask_c = ev.mask_flags(candidate_ids, seed, rho)
        masked_candidates = [mask_c[candidate_id] for candidate_id in candidate_ids]
        masked_train = mask_rows(train_rows, mask_q, mask_c, task.mask_fields)
        for key, (method_name, factory, _kind) in registry.items():
            print(f"[{task.task_id}] baseline rho={rho} {method_name} ...", flush=True)
            scorer = factory()
            validation_ids = task.validation_ids
            test_ids = task.test_ids
            candidate_pool = cfg["evaluation"].get("candidate_pool")
            if key == "bm25f":
                scorer.fit(task.candidates, masked_candidates)
            else:
                train_use = masked_train
                if key == "ditto":
                    train_limit = ditto_cfg.get("train_limit")
                    query_limit = ditto_cfg.get("query_limit")
                    if train_limit:
                        train_use = masked_train[: int(train_limit)]
                    if query_limit:
                        validation_ids = task.validation_ids[: int(query_limit)]
                        test_ids = task.test_ids[: int(query_limit)]
                        if candidate_pool:
                            candidate_pool = f"{candidate_pool}_ditto_sub{int(query_limit)}"
                scorer.fit(
                    train_use,
                    task.queries,
                    task.candidates,
                    masked_queries=mask_q,
                    masked_candidates=masked_candidates,
                )
            validation_scores, validation_labels, _ = _score_baseline(task, validation_ids, scorer, mask_q, masked_candidates)
            test_scores, _, test_spans = _score_baseline(task, test_ids, scorer, mask_q, masked_candidates)
            normalization = str(cfg["baselines"].get("normalization") or "minmax")
            if normalization != "minmax":
                raise ValueError(f"unsupported baseline normalization: {normalization!r}")
            validation_norm, test_norm = ev.normalize_scores(validation_scores, test_scores)
            histogram_bins = int(cfg["evaluation"].get("histogram_bins") or ev.HISTOGRAM_BINS)
            positive, negative = ev.histogram_from_scores(validation_norm, validation_labels, bins=histogram_bins)
            threshold = ev.threshold_from_histogram(positive, negative)
            pool_sizes = {query_id: task.pool_size(query_id) for query_id in test_ids}
            predictions = [
                (
                    query_id,
                    task.gold.get(query_id, set()),
                    [str(candidate["id"]) for candidate in task.pool_candidates(query_id)],
                    test_norm[start:end],
                )
                for query_id, start, end in test_spans
            ]
            if task.candidate_mode == "full":
                candidate_count: float = len(task.candidates)
            else:
                candidate_count = round(float(np.mean(list(pool_sizes.values()))), 2)
            query_path = _query_set_path(cfg, output_dir, rho, method_name)
            row = ev.aggregate_predictions(
                predictions,
                threshold=threshold,
                rho=rho,
                method=method_name,
                pool_sizes=pool_sizes,
                output_path=query_path,
                model_type=str(cfg["baselines"].get("model_type") or "baseline"),
                candidate_count_per_query=candidate_count,
                query_label_state=str(cfg["evaluation"]["query_state"]),
                evaluation_label_caveat=str(cfg["evaluation"]["label_caveat"]),
                candidate_pool=candidate_pool,
            )
            rows.append(row)
            with comparison_path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
            print(
                f"[{task.task_id}] baseline rho={rho} {method_name} "
                f"F1={row['f1']:.4f} P={row['precision']:.4f} R={row['recall']:.4f} tau={threshold:.4f}",
                flush=True,
            )
            del scorer, validation_scores, test_scores

    manifest = {
        "task_id": task.task_id,
        "protocol": "full_candidate_library" if task.candidate_mode == "full" else "district_block_candidate_pool",
        "methods": methods,
        "ratios": list(ratios),
        "seed": seed,
        "stats": task.stats,
        "ditto": ditto_cfg,
        "config_path": cfg.get("config_path"),
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[{task.task_id}] baselines -> {comparison_path}", flush=True)
    return {"comparison": str(comparison_path), "rows": rows, "manifest": manifest}


# ---------------------------------------------------------------------------
# Merge
# ---------------------------------------------------------------------------


def merge_comparisons(main_csv: Path, baseline_csv: Path, output_csv: Path, order: Sequence[str]) -> Path:
    rows = ev.read_rows(main_csv) + ev.read_rows(baseline_csv)
    order_index = {name: index for index, name in enumerate(order)}
    rows.sort(key=lambda row: (float(row["rho"]), order_index.get(row["method"], 99)))
    fields = list(rows[0].keys()) if rows else []
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return output_csv
